// The page of somebody apps are shared with (../guests.go). Each app is on its own: it is taken, updated and renewed by
// itself, and what is left stays here.
import {
  ease,
  home,
  mix,
  part,
  Scene,
  seat,
  skyAt,
  slow,
  wagons,
} from "./scene.js";

const $ = (id) => document.getElementById(id);
const CODE = location.pathname.split("/")[2] ?? "";
const LINK = `${location.origin}/get/${CODE}`;
const demo = CODE === "demo" ? await import("./demo.js") : undefined;
const UA = navigator.userAgent;
const device = demo?.device ?? {
  phone: /iPhone/.test(UA),
  alone:
    navigator.standalone === true ||
    matchMedia("(display-mode: standalone)").matches,
  safari: /Version\/[\d.]+.*Safari\//.test(UA),
  ios: Number(/Version\/(\d+)/.exec(UA)?.[1] ?? 99),
};
const still = matchMedia("(prefers-reduced-motion: reduce)");

// ---- What there is ----------------------------------------------------------------------------------------

let now; // what the server said last (Got in guests.go)
let away = false; // there is no signal, and it is from before
let view = ""; // keep, moving, off, or an app's own page: "app harbor"
let wrong = ""; // what could not be done
let copied = false;
let read = 0; // when it was
const hops = new Map(); // an app that arrived while somebody looked: {at, was}
const signed = new Map(); // and one whose signature did
let phone = []; // whose place in the phone is whose
let entered = 0; // when this moment began
let here = false; // the train stands there already
let was = "";

const ago = (key) => (key === undefined ? -1 : clock() - key);
const clock = () => performance.now() / 1000;
const apps = () => now?.apps ?? [];
const goes = (a) => a.going || !["in", "left"].includes(a.state);

async function ask(what, body) {
  if (demo) return demo.ask(what, body);
  const res = await fetch(
    `/get/${CODE}/${what}`,
    body === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  const said = await res.json().catch(() => ({}));
  if (!res.ok)
    throw Object.assign(
      new Error(said.says ?? "That did not work. Try it again."),
      { status: res.status },
    );
  return said;
}

/** Takes what the server says, and has what changed move. */
function take(next) {
  const before = new Map(apps().map((a) => [a.id, a]));
  const first = !now || now.is !== next.is;
  if (now?.is === "checking" && next.is === "yours") passed = clock();
  now = next;
  if (next.is === "yours" || next.is === "checking") {
    for (const a of apps()) {
      const had = before.get(a.id);
      if (first || !had) continue;
      if (a.state === "in" && !a.going && goes(had))
        hops.set(a.id, {
          at: clock(),
          was: had.state === "in" ? "get" : had.state,
        });
      if (had.state === "sign" && a.state === "get") signed.set(a.id, clock());
      if (goes(a) && hops.has(a.id)) hops.delete(a.id); // there is more for it already
    }
    if (first)
      phone = apps()
        .filter((a) => !["sign", "get"].includes(a.state))
        .map((a) => a.id);
    for (const a of apps())
      if (!["sign", "get"].includes(a.state) && !phone.includes(a.id))
        phone.push(a.id);
    phone = phone.filter((id) =>
      apps().some(
        (a) => a.id === id && a.state !== "get" && a.state !== "sign",
      ),
    );
  }
  scene.sign = now.name ?? "";
  scene.has(apps(), wakes);
  if (now.home && !demo && !document.querySelector("link[rel=manifest]")) {
    const l = document.createElement("link");
    l.rel = "manifest";
    l.href = `/get/${CODE}/app.webmanifest?k=${encodeURIComponent(now.home)}`;
    document.head.append(l);
  }
  if (now.name && now.owner) document.title = `Apps from ${now.owner}`;
  try {
    if (!demo)
      localStorage.setItem(
        `get ${CODE}`,
        JSON.stringify({ at: Date.now(), now }),
      );
  } catch {
    // (a page that may keep nothing works the same with a signal)
  }
}

let looking = 0;
let busy = false;
let drawn = ""; // what the page was last told
async function look() {
  clearTimeout(looking);
  if (busy) return;
  busy = true;
  try {
    const next = await ask("state");
    away = false;
    read = Date.now();
    take(next);
  } catch (e) {
    if (e.status !== 429) {
      if (!now) {
        try {
          const kept = JSON.parse(
            localStorage.getItem(`get ${CODE}`) ?? "null",
          );
          if (kept) {
            read = kept.at;
            take(kept.now);
          }
        } catch {
          // (there is none)
        }
      }
      away = true;
    }
  } finally {
    busy = false;
    const said = JSON.stringify([now, away]);
    if (said !== drawn) wakes(); // (the same again moves nothing)
    drawn = said;
    const soon =
      now?.is === "adding" ||
      apps().some((a) => a.going) ||
      pressed > Date.now() - 20_000;
    if (!document.hidden)
      looking = setTimeout(
        look,
        demo
          ? 150
          : away
            ? 5000
            : soon
              ? 1500
              : now?.is === "checking" || apps().some((a) => a.state === "sign")
                ? 8000
                : 30_000,
      );
  }
}
let pressed = 0;
let passed; // Apple said yes while somebody looked

// ---- Words ------------------------------------------------------------------------------------------------

const safe = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const day = (s) => {
  const d = new Date(`${s}T12:00:00`);
  const far =
    d.getFullYear() !== new Date().getFullYear() &&
    d - Date.now() > 200 * 864e5;
  return d.toLocaleDateString("en-US", {
    month: "long",
    day: "numeric",
    ...(far ? { year: "numeric" } : {}),
  });
};
const mb = (n) => `${Math.max(1, Math.round(n / 1e6))} MB`;
const lasted = (ms) => {
  const m = Math.max(0, Math.floor(ms / 60_000));
  return m < 1
    ? "just now"
    : m < 60
      ? `${m} ${m === 1 ? "minute" : "minutes"}`
      : m < 48 * 60
        ? `${Math.floor(m / 60)} ${m < 120 ? "hour" : "hours"}`
        : `${Math.floor(m / 1440)} days`;
};
const state = (kind, text) =>
  `<span class="state ${kind}"><span class="dot"></span><span>${text}</span></span>`;
const line = (name, more = "", end = "") =>
  `<li class="plain"><span><b>${name}</b>${more ? `<small>${more}</small>` : ""}</span><span>${end}</span></li>`;
const link = (name, more, to) =>
  `<li class="plain"><span><button type="button" class="row" data-to="${to}">${name}</button>${more ? `<small>${more}</small>` : ""}</span><span class="arrow" aria-hidden="true">›</span></li>`;
const go = (name, to, kind = "") =>
  `<button type="button" class="go ${kind}" data-do="${to}">${name}</button>`;
const picture = (a) =>
  a.icon
    ? `<img class="ic" src="${safe(a.icon)}" alt="" />`
    : `<span class="ic" aria-hidden="true">${safe(a.name[0])}</span>`;

const FULL = {
  get: "Get",
  update: "Update",
  renew: "Renew",
  back: "Bring back",
};
const DONE = {
  sign: "Installed",
  get: "Installed",
  update: "Updated",
  renew: "Renewed",
  back: "Opens again",
};
const percent = (a) => `${Math.round((a.share ?? 0) * 100)}%`;

const under = (a) => {
  const did = hops.get(a.id)?.was;
  switch (a.state) {
    case "in":
      return (did === "renew" || did === "back") && a.ends
        ? `Opens until ${day(a.ends)}`
        : `Version ${safe(a.version)}`;
    case "sign":
      return "Gets its signature for this iPhone";
    case "update":
      return `${safe(a.newer)}${a.new ? `: ${safe(a.new[0].toLowerCase() + a.new.slice(1))}` : " is here"}`;
    case "renew":
      return `Opens until ${day(a.ends)}. Nothing in it changes`;
    case "back":
      return "Its year ran out. Don’t delete it, bring it back";
    case "left":
      return "It closes the next time you open it online";
    default:
      return (a.fresh ? "New. " : "") + safe(a.says || `Version ${a.version}`);
  }
};
const end = (a) => {
  if (a.going)
    return state(
      "now",
      a.going === "asked" ? "iOS asks" : `<span class="share"></span>`,
    );
  if (a.state === "in")
    return state("ok", hops.has(a.id) ? DONE[hops.get(a.id).was] : "Newest");
  if (a.state === "left") return state("then", "Not shared");
  if (a.state === "sign") return state("now", "Signing");
  if (away) return state("then", "No signal");
  return `<button type="button" class="get ${a.state === "get" ? "" : "main"}" data-put="${a.id}" aria-label="${FULL[a.state]} ${safe(a.name)}">${FULL[a.state]}</button>`;
};
const rowOf = (a) =>
  `${picture(a)}<span><button type="button" class="row" data-to="app ${a.id}">${safe(a.name)}</button><small>${under(a)}</small></span><span>${end(a)}</span>`;

const from = () => safe(now?.owner ?? "");
const alone = () => apps().length === 1;
const foot = () =>
  `<h2>This page</h2><ul>${
    device.alone
      ? now.rings || !("PushManager" in window || demo)
        ? ""
        : link(
            "Tell me when something is new",
            "One message for each update, never at night",
            "rings",
          )
      : link(
          "Keep it on your Home Screen",
          "Then it can tell you when something new is here",
          "keep",
        )
  }${link("I have a new iPhone", "Move everything to it", "moving")}${link("Take this iPhone off", `The apps stop here, and ${from()} no longer sees it`, "off")}</ul><p class="fine">${from()} sees which apps are on this iPhone and when they were last opened. Nothing of what is in them.</p>`;

function news() {
  const all = apps();
  if (all.every((a) => ["get", "sign"].includes(a.state)))
    return alone()
      ? "iOS asks once, then it is on your Home Screen."
      : "Each app is on its own. What you leave stays here, for whenever you want it.";
  const says = [];
  const tell = (what, one, more) => {
    const l = all.filter((a) => a.state === what);
    if (l.length) says.push(l.length === 1 ? one(l[0]) : more(l));
  };
  tell(
    "back",
    (a) => `${a.name} has stopped opening.`,
    (l) => `${l.length} apps have stopped opening.`,
  );
  tell(
    "renew",
    (a) => `${a.name} needs renewing by ${day(a.ends)}.`,
    (l) =>
      `${l.length} apps need renewing by ${day(l.map((a) => a.ends).sort()[0])}.`,
  );
  tell(
    "update",
    (a) => `There is an update for ${a.name}.`,
    (l) => `There are ${l.length} updates.`,
  );
  tell(
    "left",
    (a) => `${now.owner} has stopped sharing ${a.name}.`,
    (l) => `${now.owner} has stopped sharing ${l.length} apps.`,
  );
  const there = all.filter((a) => a.state === "get" || a.state === "sign");
  const fresh = there.filter((a) => a.fresh);
  if (fresh.length) says.push(`${now.owner} added ${fresh[0].name}.`);
  else if (there.length)
    says.push(
      there.length === 1
        ? `${there[0].name} is here if you want it.`
        : `${there.length} more are here if you want them.`,
    );
  return says.length
    ? says.slice(0, 2).join(" ")
    : alone()
      ? "It is up to date."
      : "All of your apps are up to date.";
}

// ---- The moments ------------------------------------------------------------------------------------------
// Each says what is in the picture `t` seconds after it began, and whether that still moves: fast, calm or not at all.

const riding = (tx, more) =>
  apps().map((a, k) => {
    const [x, y, s] = seat(k, apps().length, tx);
    return { x, y, s, ride: 1, ...(more ? more(k) : {}) };
  });
const resting = (px) =>
  apps().map((a) => {
    const at = phone.indexOf(a.id);
    if (at < 0) return { o: 0 };
    const [x, y, s] = home(at, apps().length, px);
    return { x, y, s };
  });
const several = () => (alone() ? apps()[0].name : `${apps().length} apps`);

const M = {
  hello: {
    title: () => `${now.owner} has ${several()} for you`,
    lead: () =>
      `Straight from ${now.owner}, not from the App Store. First your iPhone goes on the list${alone() ? "." : ", then you take the ones you like."}`,
    body: () =>
      `${now.note ? `<div class="note">“${safe(now.note)}”<small>${from()}</small></div>` : ""}${go("Add this iPhone", "add")}<ul>${apps()
        .map(
          (a) =>
            `<li>${picture(a)}<span><b>${safe(a.name)}</b><small>${safe(a.says)}</small></span><span></span></li>`,
        )
        .join(
          "",
        )}</ul><p class="fine">${from()} will see the model, the iOS version and Apple’s number for this iPhone.</p>`,
    run: (t) => {
      const a = slow(part(t, 0, 2.1));
      const tx = mix(-520, 80, a);
      return {
        train: tx,
        station: 291,
        laid: slow(part(t, 0, 0.4)),
        goes: a < 0.99,
        icons: riding(tx, (k) => ({
          k:
            1 +
            0.16 * Math.sin(part(t, 2.1 + k * 0.12, 2.6 + k * 0.12) * Math.PI),
        })),
      };
    },
    moves: (t) => t < 2.7 + apps().length * 0.12 && "fast",
  },
  settings: {
    title: () => "Now two taps in Settings",
    lead: () =>
      "Open Settings, do what the little iPhone does, and come back. This page notices by itself.",
    body: () =>
      `<ul>${line("1. Tap Profile Downloaded", "Near the top of Settings")}${line("2. Tap Install", "It asks for your iPhone’s passcode")}${line("3. Come back here", "", state("now", "Watching"))}</ul><p class="fine">The profile reads one number and then removes itself. It changes nothing on your iPhone.</p><div class="two">${go("Ask for the profile again", "add", "quiet")}</div>`,
    run: () => ({ train: -108, big: 222, icons: riding(-108) }),
    moves: () => "fast",
  },
  wait: {
    title: (t) => (t < 1.2 ? `Hello, ${now.phone}` : "Waiting for Apple"),
    lead: (t) =>
      t < 1.2
        ? `It is on ${now.owner}’s list now.`
        : "Apple checks each new iPhone. This is usually done within minutes.",
    body: () =>
      `<ul>${line("This iPhone is added", "", state("ok", "Done"))}${line("Apple accepts it", "", state("now", `For ${lasted(Date.now() - new Date(now.since)).replace("just now", "a moment")}`))}</ul><p class="fine">Only the first time. After that every app comes without waiting.</p>`,
    run: (t) => {
      const tx = mix(-420, 106, slow(part(t, 0, 1.5)));
      return { train: tx, signal: 296, arm: 0, icons: riding(tx) };
    },
    moves: (t) => (t < 1.6 ? "fast" : "calm"),
  },
  yes: {
    title: () => "Apple said yes",
    lead: () => "On to your apps.",
    body: () =>
      `<ul>${line("This iPhone is added", "", state("ok", "Done"))}${line("Apple accepts it", "", state("ok", "Done"))}</ul>`,
    run: (t) => {
      const way = 1000 * ease(part(t, 0.5, 4.1));
      return {
        train: 106,
        way,
        goes: way > 0 && way < 1000,
        signal: 296 - way,
        arm: part(t, 0, 0.45),
        cell: 1284 - way,
        station: 1092 - way,
        icons: riding(106),
      };
    },
    moves: () => "fast",
  },
  long: {
    title: () => "Apple is still checking",
    lead: () =>
      "The first time this can take a few days. Close this page and open the link again later. The train waits for you.",
    body: () =>
      `<ul>${line("This iPhone is added", "", state("ok", "Done"))}${line("Apple accepts it", "", state("now", `For ${lasted(Date.now() - new Date(now.since))}`))}</ul>${device.alone ? "" : `<ul>${link("Keep this page on your Home Screen", "Then it tells you when something is here", "keep")}</ul>`}`,
    run: (t) => ({
      train: 106,
      signal: 296,
      moon: ((t / 16) % 0.98) + 0.01,
      snow: 1,
      icons: riding(106),
    }),
    moves: () => "calm",
  },
  page: {
    title: () =>
      apps().every((a) => ["get", "sign"].includes(a.state))
        ? alone()
          ? `${apps()[0].name} is yours to take`
          : "Take the ones you like"
        : `Good to see you, ${now.name}`,
    lead: news,
    body: () =>
      `${now.note && !phone.length ? `<div class="note">“${safe(now.note)}”<small>${from()}</small></div>` : ""}<ul id="shelf"></ul>${foot()}`,
    run: pageRuns,
    moves: pageMoves,
  },
  app: {
    title: () => one()?.name ?? "",
    lead: () =>
      `${one()?.says ? `${one().says.replace(/\.$/, "")}, from` : "From"} ${now.owner}.`,
    body: () => {
      const a = one();
      if (!a) return go("All apps", "back", "quiet");
      const can = a.going || !["in", "left", "sign"].includes(a.state);
      const words = !a.going
        ? FULL[a.state]
        : a.going === "asked"
          ? "iOS is asking you now"
          : `<span class="share"></span>`;
      const had = !["get", "sign"].includes(a.state);
      const until =
        a.state === "renew"
          ? [`Opens until ${day(a.ends)}`, "Renewing starts a new year"]
          : a.state === "back"
            ? [
                `Stopped opening on ${day(a.ends)}`,
                "Don’t delete it. What you made in it is still there",
              ]
            : a.ends
              ? [`Opens until ${day(a.ends)}`, "Each update starts a new year"]
              : undefined;
      return `${can ? `<button type="button" class="go" data-put="${a.id}" ${a.going || away ? "disabled" : ""}>${words}<i class="bar"></i></button>` : ""}<ul>${a.state === "update" ? line(`New in ${safe(a.newer)}`, safe(a.new)) : ""}${line(
        `Version ${safe(a.version ?? "")}`,
        had ? "On your iPhone" : a.size ? mb(a.size) : "",
        a.going
          ? ""
          : a.state === "in"
            ? state("ok", hops.has(a.id) ? DONE[hops.get(a.id).was] : "Newest")
            : a.state === "sign"
              ? state("now", "Signing")
              : a.state === "left"
                ? state("then", "Not shared")
                : "",
      )}${until && a.state !== "left" ? line(...until) : ""}${line(`What ${from()} can see`, "The version and when it was last opened. Nothing of what is in it")}</ul>${
        a.state === "in" && !a.going && !away
          ? `<ul><li class="plain"><span><button type="button" class="row" data-put="${a.id}">Deleted it by accident?</button><small>Get it back from here</small></span><span class="arrow" aria-hidden="true">›</span></li></ul>`
          : ""
      }<div class="two">${go("All apps", "back", "quiet")}</div>`;
    },
    run: appRuns,
    moves: (t) =>
      t < 0.8 ||
      one()?.going ||
      (ago(hops.get(one()?.id)?.at) < 3 && hops.has(one()?.id))
        ? "fast"
        : "calm",
  },
  moving: {
    title: () => "Moving to a new iPhone",
    lead: () =>
      `Open this same link on the new one and add it there. ${now.owner} says yes, and your apps are there for you.`,
    body: () =>
      `<ul>${line("1. Open the link on the new iPhone", safe(LINK.replace(/^https?:\/\//, "")))}${line(`2. ${from()} allows it`, `One press for ${from()}`)}${line("3. Take your apps there", "One by one, the ones you still want. What is in them comes with your iPhone’s own backup or their own sync")}</ul><div class="two">${go(copied ? "Copied" : "Copy my link", "copy")}${go("Back", "back", "quiet")}</div>`,
    run: (t) => {
      const u = t % 6;
      const all = apps().length;
      return {
        cell: 284,
        cell2: 36,
        icons: apps().map((_, k) => {
          const f = home(k, all, 36);
          const g = home(k, all, 284);
          const p =
            ease(part(u, 1 + k * 0.25, 2 + k * 0.25)) * (1 - part(u, 5.6, 6));
          return {
            x: mix(f[0], g[0], p),
            y: mix(f[1], g[1], p) - Math.sin(p * Math.PI) * 50,
            s: f[2],
            r: p > 0 && p < 1 ? p * 360 : 0,
          };
        }),
      };
    },
    moves: (t) => t < 30 && "fast",
  },
  keep: {
    title: () => "Keep this page",
    lead: () =>
      "On your Home Screen this page can tell you when something new is here, or when an app needs renewing.",
    body: () =>
      `<ul>${line("1. Tap Share", "The square with an arrow, in Safari")}${line("2. Tap Add to Home Screen", "It gets a small train for an icon")}${line("3. Open it from there", "It asks whether it may tell you things")}</ul><p class="fine">At most one message for each update, never at night.</p><div class="two">${go("Back", "back", "quiet")}</div>`,
    run: () => ({ station: 92, cars: 0, cell: 284, icons: resting(284) }),
  },
  off: {
    title: () => "Take this iPhone off?",
    lead: () =>
      `${alone() ? `${apps()[0].name} closes` : "Your apps close"} the next time you open ${alone() ? "it" : "them"} online, and ${now.owner} no longer sees this iPhone.`,
    body: () =>
      `<div class="two">${go("Take it off", "off", "danger")}${go("Stay", "back", "quiet")}</div><p class="fine">Changed your mind later? Ask ${from()} for a new link.</p>`,
    run: () => ({ station: 92, cars: 0, cell: 284, icons: resting(284) }),
  },
  over: {
    title: () => "Sharing has ended",
    lead: () =>
      `${now.owner || "The owner"} no longer shares apps through this link. Thanks for trying them.`,
    body: () =>
      `<ul>${line("The apps close", "The next time you open one online. You can delete them")}${line("Forgotten", `${from() || "The owner"}’s page no longer has this iPhone`)}</ul>`,
    run: () => ({ buffer: 300, cars: 0, moon: 0.72, icons: [] }),
    moves: () => "calm",
  },
  ended: {
    title: () => "This link has ended",
    lead: () =>
      `It was not opened within a week. Ask ${now.owner || "whoever sent it"} for a new one.`,
    body: () => "",
    run: () => ({ buffer: 300, icons: [], moon: 0.3 }),
    moves: () => "calm",
  },
  none: {
    title: () => "This link leads nowhere",
    lead: () => "Look whether all of it was copied, or ask for it once more.",
    body: () => "",
    run: () => ({ buffer: 300, icons: [], moon: 0.3 }),
    moves: () => "calm",
  },
  whose: {
    title: () => `Is this ${now.name}’s ${now.phone}?`,
    lead: () =>
      "This link belongs to that iPhone. On another one its apps won’t open.",
    body: () =>
      `<div class="two">${go("Yes, it is mine", "add")}${go("No, this is my new one", "add", "quiet")}</div><p class="fine">Your iPhone says which one it is, in two taps. Someone else? Ask ${from()} for a link of your own.</p>`,
    run: () => ({ station: 276, cell: 120, icons: [] }),
  },
  asks: {
    title: () => `${now.owner} is asked`,
    lead: () =>
      `Your new ${now.phone} waits until ${now.owner} allows it. This page notices by itself.`,
    body: () =>
      `<ul>${line("This iPhone is known", "", state("ok", "Done"))}${line(`${from()} allows it`, "", state("now", "Waiting"))}</ul>`,
    run: (t) => ({ signal: 200, moon: ((t / 24) % 0.98) + 0.01, icons: [] }),
    moves: () => "calm",
  },
  computer: {
    title: () => "Open this on your iPhone",
    lead: () =>
      "The apps only run there. Point its camera at this code, or send yourself the link.",
    body: () =>
      `<canvas class="code" id="code" role="img" aria-label="The link as a square code"></canvas>${go(copied ? "Copied" : "Copy the link", "copy", "quiet")}`,
    run: () => ({ desk: 100, icons: [], moon: 0.7 }),
  },
  browser: {
    title: () => "Open this in Safari",
    lead: () =>
      "iOS lets only Safari add an iPhone. Copy the link and open it there.",
    body: () =>
      `${go(copied ? "Copied" : "Copy the link", "copy")}<p class="fine">You are inside another app now, which opened the link itself.</p>`,
    run: () => ({ train: 70, signal: 296, icons: riding(70) }),
  },
  old: {
    title: () => "Update iOS first",
    lead: () =>
      `${alone() ? "This app needs" : "These apps need"} iOS ${now.needs}, and this iPhone has iOS ${device.ios}.`,
    body: () =>
      `<ul>${line("Settings, General, Software Update", "Then open this link again. It waits")}</ul>`,
    run: () => ({ train: 70, signal: 296, icons: riding(70) }),
  },
  offline: {
    title: () => "No signal just now",
    lead: () =>
      `This is how it was ${lasted(Date.now() - read).replace("just now", "a moment")} ago. Your apps open as always.`,
    body: () => `<ul id="shelf"></ul>`,
    run: () => ({ station: 92, cars: 0, cell: 284, icons: resting(284) }),
    gray: true,
  },
  nothing: {
    title: () => "No signal just now",
    lead: () => "This page comes as soon as there is one.",
    body: () => "",
    run: () => ({ station: 92, cars: 0, icons: [] }),
    gray: true,
  },
};
const one = () => apps().find((a) => a.id === view.slice(4));

// The picture is the state: what is in the phone is installed, what stands on the train is there to be taken.
const onTrain = () => apps().filter((a) => goes(a) || hops.has(a.id));
const comes = (t) => mix(-420, 106, slow(part(t, 0, 1.7)));
/** How far the train has gone away, after the last app that somebody took. */
function leaves(all) {
  if (!all.length || !all.every((a) => hops.has(a.id))) return 0;
  return ease(
    part(clock() - Math.max(...all.map((a) => hops.get(a.id).at)), 2, 4.6),
  );
}
/** Those that are off the shelf, and are taken away once while somebody looks. */
const taken = () =>
  onTrain().length
    ? []
    : apps().filter((a) => a.state === "left" && !seen.has(a.id));
const seen = new Set();

function pageRuns(t) {
  const all = onTrain();
  const n = apps().length;
  const gone = taken();
  if (gone.length) {
    const l = ease(part(t, 1.9, 2.9));
    const tx = t < 3.1 ? comes(t) : mix(106, -520, ease(part(t, 3.1, 5.2)));
    if (t > 5.4) gone.forEach((a) => seen.add(a.id));
    return {
      train: tx,
      cars: wagons(gone.length),
      of: gone.length,
      goes: t < 1.6 || t > 3.2,
      station: 92,
      cell: 284,
      icons: resting(284).map((i, k) => {
        const j = gone.indexOf(apps()[k]);
        if (j < 0 || i.o === 0) return i;
        const q = seat(j, gone.length, tx);
        return {
          x: mix(i.x, q[0], l),
          y: mix(i.y, q[1], l) - Math.sin(l * Math.PI) * 62,
          s: mix(i.s, q[2], l),
          ride: l === 1,
          r: l > 0 && l < 1 ? -l * 360 : 0,
        };
      }),
    };
  }
  const away_ = leaves(all);
  if (away_ === 1) {
    for (const a of all) landed.add(a.id);
  }
  const on = all.filter((a) => !landed.has(a.id));
  const tx = on.length ? (here ? 106 : comes(t)) - away_ * 640 : -900;
  return {
    train: tx,
    cars: wagons(on.length),
    of: on.length || 1,
    goes: on.length > 0 && ((!here && t < 1.6) || (away_ > 0 && away_ < 1)),
    station: 92,
    cell: 284,
    under: apps().flatMap((a, k) =>
      goes(a) && phone.includes(a.id)
        ? [{ k, gray: a.state === "back", at: phone.indexOf(a.id) }]
        : [],
    ),
    icons: apps().map((a, k) => {
      const at = phone.indexOf(a.id);
      const b = home(Math.max(0, at < 0 ? phone.length : at), n, 284);
      const j = on.indexOf(a);
      if (j < 0)
        return a.state === "left" ? { o: 0 } : { x: b[0], y: b[1], s: b[2] };
      const c = seat(j, on.length, tx);
      const did = hops.get(a.id);
      const u = did ? ago(did.at) : -1;
      const h = ease(part(u, 0, 0.9));
      const land = part(u, 0.9, 1.5);
      const new_ = signed.get(a.id);
      return {
        x: mix(c[0], b[0], h),
        y: mix(c[1], b[1], h) - Math.sin(h * Math.PI) * 62,
        s: mix(c[2], b[2], h),
        k: 1 + 0.2 * Math.sin(land * Math.PI),
        r: h > 0 && h < 1 ? h * 360 : 0,
        ride: h === 0,
        land,
        ring: a.going && !did ? shown(a) : null,
        stamp: did
          ? 0
          : new_
            ? part(ago(new_), 0, 0.35)
            : ["renew", "back"].includes(a.state)
              ? 1
              : 0,
        fresh: (a.state === "update" || a.fresh) && h < 1 ? 1 - h : 0,
      };
    }),
  };
}
const landed = new Set();
function pageMoves(t) {
  const all = onTrain().filter((a) => !landed.has(a.id));
  if (
    taken().length ||
    (!here && all.length && t < 1.8) ||
    all.some((a) => a.going)
  )
    return "fast";
  if (
    [...hops].some(([id, h]) => !landed.has(id) && ago(h.at) < 5) ||
    [...signed.values()].some((s) => ago(s) < 0.5)
  )
    return "fast";
  return all.some((a) => a.state === "update" || a.fresh) && t < 30
    ? "calm"
    : false;
}
/** A ring that goes on evenly between two answers of the server. */
const rings = new Map();
function shown(a) {
  const to = a.going === "asked" ? 0 : (a.share ?? 0);
  const at = rings.get(a.id) ?? { v: 0, t: clock() };
  const dt = clock() - at.t;
  const v =
    to <= at.v ? to : Math.min(to, at.v + dt * Math.max(0.25, (to - at.v) * 2));
  rings.set(a.id, { v, t: clock() });
  return v;
}

function appRuns(t) {
  const a = one();
  const n = apps().length;
  if (!a) return { station: 92, cars: 0, cell: 284, icons: resting(284) };
  const j = ease(part(t, 0, 0.7));
  const did = hops.get(a.id);
  const inside = a.state === "in" && !did;
  const at = phone.indexOf(a.id);
  const b = home(at < 0 ? phone.length : at, n, 284);
  const u = did ? ago(did.at) : -1;
  const h = ease(part(u, 0, 0.9));
  const land = part(u, 0.9, 1.5);
  const y = 138 + Math.sin(t * 1.6) * 3 * j;
  const f = {
    x: mix(inside ? b[0] : -60, 132, j),
    y:
      mix(inside ? b[1] : 150, y, j) -
      (inside ? Math.sin(j * Math.PI) * 30 : 0),
    s: mix(inside ? b[2] : 1.6, 2.1, j),
  };
  return {
    cars: 0,
    station: h === 1 ? mix(-170, 92, slow(part(u, 1.1, 2.3))) : null,
    cell: 284,
    under: apps().flatMap((x, k) =>
      goes(x) && phone.includes(x.id) && x !== a
        ? [{ k, gray: x.state === "back", at: phone.indexOf(x.id) }]
        : [],
    ),
    icons: apps().map((x) => {
      if (x !== a) {
        const i = phone.indexOf(x.id);
        if (x.state !== "in" || i < 0) return { o: 0 };
        const c = home(i, n, 284);
        return { x: c[0], y: c[1], s: c[2] };
      }
      return {
        x: mix(f.x, b[0], h),
        y: mix(f.y, b[1], h) - Math.sin(h * Math.PI) * 50,
        s: mix(f.s, b[2], h),
        r: h > 0 && h < 1 ? h * 360 : 0,
        k: 1 + 0.2 * Math.sin(land * Math.PI),
        land,
        ring: a.going && !did ? shown(a) : null,
        gray: a.state === "left" ? 0.82 : 0,
      };
    }),
  };
}

// ---- Which one it is ----------------------------------------------------------------------------------------

function moment() {
  if (!now) return away ? "nothing" : undefined;
  switch (now.is) {
    case "none":
    case "ended":
    case "over":
      return now.is;
  }
  if (away) return apps().length && now.is === "yours" ? "offline" : "nothing";
  if (!device.phone) return "computer";
  switch (now.is) {
    case "new":
      return now.needs > device.ios
        ? "old"
        : device.safari
          ? "hello"
          : "browser";
    case "adding":
      return "settings";
    case "whose":
      return device.safari || device.alone ? "whose" : "browser";
    case "asks":
      return "asks";
    case "checking":
      if (view === "keep") return "keep";
      return Date.now() - new Date(now.since) > 10 * 60_000 ? "long" : "wait";
  }
  if (passed !== undefined && clock() - passed < 4.3) return "yes";
  if (view.startsWith("app ") && one()) return "app";
  return M[view] ? view : "page";
}

// ---- Drawing -----------------------------------------------------------------------------------------------

const scene = new Scene($("scene"));
const hour = () => (scene.sky = demo?.sky?.() ?? skyAt(new Date().getHours()));
let words = "";
let html;
let frame = 0;
let timer = 0;
let onScreen = true;
new IntersectionObserver((e) => {
  onScreen = e.at(-1).isIntersecting;
  wakes();
}).observe($("scene"));

/** Something may be another: it is drawn once, and goes on while anything moves. */
function wakes() {
  if (frame) return;
  clearTimeout(timer);
  timer = 0;
  frame = requestAnimationFrame(tick);
}

function tick() {
  frame = 0;
  const which = moment();
  if (!which) return;
  const at = clock();
  if (which !== was) {
    here =
      was === "yes" ||
      (was === "app" && which === "page") ||
      (was !== "" && which === "page" && was !== "hello");
    was = which;
    entered = at;
    html = undefined;
    if (which !== "page" && which !== "app") $("body").replaceChildren();
    document.body.classList.toggle("gray", !!M[which].gray);
    hour();
  }
  const m = M[which];
  const t = still.matches ? 99 : at - entered;
  const n = Math.max(1, apps().length);
  if (onScreen) {
    scene.size();
    scene.draw(
      { n, ...m.run(t) },
      still.matches ? 0 : at - entered,
      still.matches ? 99 : at,
    );
  }
  says(m, still.matches ? 99 : at - entered);
  const moves = still.matches
    ? undefined
    : (m.moves?.(at - entered) ?? undefined);
  const played =
    at - scene.toots < 1.2 ||
    [...scene.jumps.values()].some((x) => at - x < 0.6);
  if (document.hidden) return;
  if (which === "yes" || (onScreen && (moves === "fast" || played)))
    frame = requestAnimationFrame(tick);
  else if (onScreen && moves === "calm") timer = setTimeout(wakes, 50);
  else if (["wait", "long", "offline"].includes(which))
    timer = setTimeout(wakes, 20_000); // (it says for how long)
}

/** Only what is another word is written, and a row never touches the one beside it. */
function says(m, t) {
  const title = m.title(t);
  const lead = m.lead(t);
  if (title + lead !== words) {
    const first = !words || still.matches;
    words = title + lead;
    for (const [id, x] of [
      ["title", title],
      ["lead", lead],
    ]) {
      const e = $(id);
      if (first || e.textContent === x) {
        e.textContent = x;
        e.classList.remove("out");
        continue;
      }
      e.classList.add("out");
      setTimeout(() => {
        if (M[was]) e.textContent = M[was][id](clock() - entered);
        e.classList.remove("out");
      }, 200);
    }
  }
  if ($("said").textContent !== wrong) $("said").textContent = wrong;
  const body = m.body(t);
  if (body !== html) {
    html = body;
    const had = document.activeElement?.dataset?.put;
    $("body").innerHTML = body;
    if (had)
      $("body")
        .querySelector(`[data-put="${had}"]`)
        ?.focus({ preventScroll: true });
    if ($("code"))
      void import("./code.js").then(
        (c) => $("code") && c.draws($("code"), LINK),
      );
  }
  shelf();
  const a = one();
  if (a && !$("shelf")) comesIn($("body"), a);
}
/** How far it is: the words around it stay, so that the bar goes on from where it was. */
function comesIn(at, a) {
  const bar = at.querySelector(".bar");
  const share = at.querySelector(".share");
  if (bar) {
    bar.hidden = !a.going;
    bar.style.transform = `scaleX(${a.going === "sending" ? (a.share ?? 0) : 0})`;
  }
  if (share && share.textContent !== percent(a)) share.textContent = percent(a);
}
const rows = new WeakMap();
function row() {
  const li = document.createElement("li");
  li.innerHTML = '<div class="all"></div><i class="bar"></i>';
  return li;
}
function shelf() {
  const u = $("shelf");
  if (!u) return;
  const all = apps();
  while (u.children.length > all.length) u.lastElementChild.remove();
  while (u.children.length < all.length) u.append(row());
  all.forEach((a, k) => {
    const li = u.children[k];
    const h = rowOf(a);
    if (rows.get(li) !== h) {
      const had = li.contains(document.activeElement)
        ? document.activeElement.dataset
        : undefined;
      rows.set(li, h);
      li.firstElementChild.innerHTML = h;
      li.classList.toggle("old", a.state === "back" || a.state === "left");
      if (had)
        (
          li.querySelector(had.put ? "[data-put]" : ".row") ??
          li.querySelector(".row")
        ).focus({ preventScroll: true });
    }
    comesIn(li, a);
  });
}

// ---- What is pressed ---------------------------------------------------------------------------------------

function shows(to, back = false) {
  view = to;
  wrong = "";
  copied = false;
  if (!back) history.pushState({ view: to }, "", location.href);
  window.scrollTo(0, 0);
  wakes();
}
window.addEventListener("popstate", (e) => shows(e.state?.view ?? "", true));

const tries = async (work) => {
  wrong = "";
  try {
    await work();
  } catch (e) {
    wrong = e instanceof TypeError ? "There is no signal just now." : e.message;
  }
  wakes();
  void look();
};

const DOES = {
  add: () =>
    tries(async () => {
      const { profile } = await ask("add", {});
      pressed = Date.now();
      if (!demo) location.href = profile;
    }),
  off: () =>
    tries(async () => {
      await ask("off", {});
      view = "";
    }),
  back: () => (history.state?.view ? history.back() : shows("", true)),
  copy: async () => {
    try {
      await navigator.clipboard.writeText(LINK);
      copied = true;
    } catch {
      wrong =
        "This browser does not let the page copy. Hold the address above instead.";
    }
    wakes();
  },
};

/** Asks for the app: iOS puts its own question over the page, and brings it. */
const puts = (id) =>
  tries(async () => {
    const a = apps().find((x) => x.id === id);
    if (!a || a.going) return;
    a.going = "asked";
    hops.delete(id);
    landed.delete(id);
    rings.delete(id);
    wakes();
    const { link: to } = await ask("install", { app: id });
    pressed = Date.now();
    if (!demo) location.href = to;
  });

/** From the Home Screen alone: Safari itself has no such right. */
const ringsHere = () =>
  tries(async () => {
    if ((await Notification.requestPermission()) !== "granted")
      throw new Error("iOS was told no. Settings, Notifications changes that.");
    await listens();
  });
/** Where this iPhone is reached, and which hour it is there: both can be another by the next time it is opened. */
async function listens() {
  const r = await navigator.serviceWorker.ready;
  const key = Uint8Array.from(
    atob(now.push.replace(/-/g, "+").replace(/_/g, "/")),
    (c) => c.charCodeAt(0),
  );
  const s = await r.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: key,
  });
  await ask("push", { ...s.toJSON(), zone: -new Date().getTimezoneOffset() });
}

document.addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b || b.disabled) return;
  const { to, do: does, put } = b.dataset;
  if (put) void puts(put);
  else if (does) void DOES[does]();
  else if (to === "rings") void ringsHere();
  else if (to) shows(to);
});
$("scene").addEventListener("click", (e) => {
  const box = e.currentTarget.getBoundingClientRect();
  const x = ((e.clientX - box.left) / box.width) * 393;
  const y = ((e.clientY - box.top) / box.height) * 268;
  const m = M[was];
  if (!m) return;
  const all = m.run(clock() - entered).icons;
  const hit = all.findIndex(
    (i) => i && i.o !== 0 && Math.hypot(x - i.x, y - i.y) < 24,
  );
  if (hit >= 0) scene.jumps.set(hit, clock());
  else scene.toots = clock();
  wakes();
});
window.addEventListener("resize", wakes);
still.addEventListener("change", wakes);
document.addEventListener("visibilitychange", () => {
  if (document.hidden) return;
  hour();
  void look();
});
window.addEventListener("online", () => void look());

if (!demo && "serviceWorker" in navigator)
  navigator.serviceWorker
    .register("/get/worker.js", { scope: "/get/" })
    .catch(() => undefined);
void document.fonts?.ready.then(wakes);
demo?.begins({
  again: () => {
    was = "";
    view = "";
    passed = undefined;
    now = undefined;
    phone = [];
    for (const m of [hops, signed, rings, landed, seen]) m.clear();
    void look();
  },
  shows,
  scene,
  wakes,
});
await look();
if (
  !demo &&
  now?.rings &&
  now.push &&
  "Notification" in window &&
  Notification.permission === "granted"
)
  void listens().catch(() => undefined);
