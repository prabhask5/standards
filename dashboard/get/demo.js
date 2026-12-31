// The page with invented apps, at /get/demo: every moment of it, with as many apps and by whatever sky one likes.
const ART = {
  Harbor: [
    "#0f5562",
    '<path d="M-2-14V5h-13z" fill="#9ad1d4"/><path d="M2-10V5h11z" fill="#e7f0f2"/><path d="M-15 9h30l-5 7h-20z" fill="#fff"/>',
    "Deliveries on a map",
    "Shows who took each delivery",
  ],
  Lantern: [
    "#f2b544",
    '<path d="M-8-4h16l5 17h-26z" fill="#3a2a12"/><circle cy="5" r="4" fill="#ffe9a8"/><path d="M-6-4a6 7 0 0 1 12 0" fill="none" stroke="#3a2a12" stroke-width="2.5"/>',
    "Lights at home",
    "A lamp for each room",
  ],
  Fern: [
    "#cfe6c4",
    '<path d="M0 15V-12" stroke="#2f6a3c" stroke-width="3" stroke-linecap="round"/><path d="M0-4c-9 0-12-5-12-9 7 0 12 3 12 9zM0 5c9 0 12-5 12-9-7 0-12 3-12 9z" fill="#3f8f52"/>',
    "Waters your plants",
    "Knows when it rained",
  ],
  Kettle: [
    "#b4552d",
    '<path d="M-10 13V0a10 10 0 0 1 20 0v13z" fill="#fbf0dd"/><path d="M10 2l6-4M-6-10h12" stroke="#fbf0dd" stroke-width="3" stroke-linecap="round"/>',
    "Tea, timed",
    "Two timers at once",
  ],
  Tide: [
    "#1f3d7a",
    '<path d="M-15-3c5-6 10-6 15 0s10 6 15 0M-15 7c5-6 10-6 15 0s10 6 15 0" fill="none" stroke="#a9c8ff" stroke-width="3.5" stroke-linecap="round"/>',
    "High and low water",
    "A week ahead",
  ],
  Pebble: [
    "#e9dfd2",
    '<ellipse cy="9" rx="14" ry="6" fill="#8b7a66"/><ellipse cy="0" rx="10" ry="5" fill="#b3a28c"/><ellipse cy="-8" rx="6" ry="4" fill="#d1c3b0"/>',
    "One small habit",
    "Rest days",
  ],
  Moth: [
    "#3d2f55",
    '<path d="M0-6C-6-15-16-12-15-3c0 8 9 9 15 4 6 5 15 4 15-4 1-9-9-12-15-3z" fill="#d9c7f0"/><path d="M0-7V10" stroke="#fff" stroke-width="2.5" stroke-linecap="round"/>',
    "A diary for the night",
    "Opens without a sound",
  ],
};
const drawn = (name) =>
  `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="-22 -22 44 44" width="132" height="132"><rect x="-22" y="-22" width="44" height="44" fill="${ART[name][0]}"/>${ART[name][1]}</svg>`)}`;
const inDays = (n) =>
  new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);

const asked = new URLSearchParams(location.search);
let many = Number(asked.get("apps") ?? 3);
let sky = asked.get("sky") ?? "";
let which = asked.get("moment") ?? "hello";
export const device = { phone: true, alone: false, safari: true, ios: 27 };
export { hue as sky };
const hue = () => sky || undefined;

let now;
let timers = [];
const later = (ms, f) => timers.push(setTimeout(f, ms));

const app = (name, state = "in", more = {}) => ({
  id: name.toLowerCase(),
  name,
  icon: drawn(name),
  says: ART[name][2],
  new: ART[name][3],
  state,
  version: state === "get" || state === "sign" ? "1.4.0" : "1.3.0",
  newer: "1.4.0",
  size: 14_200_000,
  ends:
    state === "renew"
      ? inDays(14)
      : state === "back"
        ? inDays(-2)
        : inDays(351),
  then: inDays(365),
  ...more,
});
const names = () => Object.keys(ART).slice(0, many);
const all = (...states) =>
  names().map((n, k) => {
    const s = states[k] ?? states.at(-1);
    return typeof s === "string" ? app(n, s) : app(n, ...s);
  });
const yours = (apps, more = {}) => ({
  is: "yours",
  owner: "Alex",
  name: "Sam",
  phone: "iPhone 17",
  since: new Date().toISOString(),
  apps,
  home: "demo",
  push: "demo",
  ...more,
});

const MOMENTS = {
  "First visit": {
    hello: [
      "Opens the link",
      () => ({
        ...yours(all("sign")),
        is: "new",
        note: "Tell me what you think of them!",
      }),
    ],
    settings: ["In Settings", () => ({ ...yours(all("sign")), is: "adding" })],
    wait: [
      "Waits for Apple",
      () => {
        later(4200, () => {
          now = yours(all("sign"));
          later(4600, signs);
        });
        return { ...yours(all("sign")), is: "checking" };
      },
    ],
    long: [
      "When Apple takes days",
      () => ({
        ...yours(all("sign")),
        is: "checking",
        since: new Date(Date.now() - 5 * 36e5).toISOString(),
      }),
    ],
    pick: [
      "Takes the ones Sam likes",
      () => {
        signs();
        return yours(all("sign"));
      },
    ],
    some: ["Took only one", () => yours(all("in", "get"))],
  },
  "Each app on its own": {
    home: ["Everything is fine", () => yours(all("in"))],
    mixed: [
      "Each somewhere else",
      () =>
        yours(
          all("update", "in", "get", "back", "renew", "in", [
            "get",
            { fresh: true },
          ]),
        ),
    ],
    update: ["An update", () => yours(all("update", "in"))],
    added: [
      "Alex adds an app",
      () =>
        yours(
          all("in").map((a, k, l) =>
            k === l.length - 1 ? app(a.name, "get", { fresh: true }) : a,
          ),
        ),
    ],
    renew: ["Renew in time", () => yours(all("renew", "in"))],
    expired: ["The year ran out", () => yours(all("back", "in"))],
    gone: [
      "Alex stops sharing one",
      () => yours(all(...(many > 1 ? ["in", "left", "in"] : ["left"]))),
    ],
    one: [
      "One app’s own page",
      () => {
        later(60, () => page.shows(`app ${names()[0].toLowerCase()}`, true));
        return yours(all("update", "in"));
      },
    ],
  },
  "The page itself": {
    moving: [
      "A new iPhone",
      () => {
        later(60, () => page.shows("moving", true));
        return yours(all("in"));
      },
    ],
    asks: [
      "Alex is asked",
      () => ({
        is: "asks",
        owner: "Alex",
        name: "Sam",
        phone: "iPhone 18 Pro",
      }),
    ],
    keep: [
      "On the Home Screen",
      () => {
        later(60, () => page.shows("keep", true));
        return yours(all("in"));
      },
    ],
    off: [
      "Sam takes the iPhone off",
      () => {
        later(60, () => page.shows("off", true));
        return yours(all("in"));
      },
    ],
    over: ["The end of the line", () => ({ is: "over", owner: "Alex" })],
  },
  "Something in the way": {
    computer: [
      "On a computer",
      () => ({ ...yours(all("sign")), is: "new" }),
      { phone: false },
    ],
    browser: [
      "Not in Safari",
      () => ({ ...yours(all("sign")), is: "new" }),
      { safari: false },
    ],
    whose: [
      "Another iPhone",
      () => ({ is: "whose", owner: "Alex", name: "Sam", phone: "iPhone 17" }),
    ],
    old: [
      "iOS is too old",
      () => ({ ...yours(all("sign")), is: "new", needs: 27 }),
      { ios: 26 },
    ],
    offline: ["No signal", () => yours(all("in"))],
    ended: ["The link has ended", () => ({ is: "ended", owner: "Alex" })],
    none: ["A link that is none", () => ({ is: "none" })],
  },
};
const find = (id) => Object.values(MOMENTS).find((g) => g[id])?.[id];
/** Apple's signatures come one after the other. */
function signs() {
  names().forEach((n, k) =>
    later(800 + k * 900, () => {
      now = {
        ...now,
        apps: now.apps.map((a) =>
          a.name === n && a.state === "sign" ? { ...a, state: "get" } : a,
        ),
      };
    }),
  );
}
const change = (id, to) => {
  now = {
    ...now,
    apps: now.apps.map((a) => (a.id === id ? { ...a, ...to } : a)),
  };
};

export async function ask(what, body) {
  if (what === "state") {
    if (which === "offline" && now && dark)
      throw new TypeError("nobody is there");
    dark = true;
    return structuredClone(now);
  }
  if (what === "add") {
    if (now.is === "whose") {
      now = { ...yours(all("in")), is: "adding" };
      later(
        3500,
        () =>
          (now = {
            is: "asks",
            owner: "Alex",
            name: "Sam",
            phone: "iPhone 18 Pro",
          }),
      );
    } else {
      now = { ...now, is: "adding" };
      later(9000, () => {
        now = { ...yours(all("sign")), is: "checking" };
        later(4200, () => {
          now = yours(all("sign"));
          later(4600, signs);
        });
      });
    }
    return { profile: "" };
  }
  if (what === "off") now = { is: "over", owner: "Alex" };
  if (what === "install") {
    const a = now.apps.find((x) => x.id === body.app);
    const from = a.state;
    change(a.id, { going: "asked" });
    for (let i = 1; i <= 6; i++)
      later(1100 + i * 310, () =>
        change(a.id, { going: "sending", share: i / 6 }),
      );
    later(3300, () =>
      change(a.id, {
        state: "in",
        going: undefined,
        share: 0,
        version: from === "update" ? a.newer : a.version,
        ends: a.then,
        fresh: false,
      }),
    );
    return { link: "" };
  }
  return {};
}
let dark = false;

let page;
function plays(id) {
  which = id;
  timers.forEach(clearTimeout);
  timers = [];
  dark = false;
  const [, make, on] = find(id) ?? find("hello");
  Object.assign(
    device,
    { phone: true, alone: false, safari: true, ios: 27 },
    on,
  );
  now = make();
}
plays(which);

export function begins(it) {
  page = it;
  const bar = document.createElement("div");
  bar.className = "moments";
  const select = (label, options, value, to) => {
    const s = document.createElement("select");
    s.setAttribute("aria-label", label);
    for (const [group, list] of options) {
      const g = document.createElement("optgroup");
      g.label = group;
      for (const [v, name] of list)
        g.append(new Option(name, v, v === value, v === value));
      s.append(g);
    }
    s.addEventListener("change", () => {
      to(s.value);
      again();
    });
    bar.append(s);
  };
  const again = () => {
    history.replaceState(
      null,
      "",
      `?${new URLSearchParams({ moment: which, apps: many, ...(sky ? { sky } : {}) })}`,
    );
    plays(which);
    page.again();
  };
  select(
    "Which moment",
    Object.entries(MOMENTS).map(([g, l]) => [
      g,
      Object.entries(l).map(([id, [name]]) => [id, name]),
    ]),
    which,
    (v) => (which = v),
  );
  select(
    "How many apps",
    [
      [
        "How many apps",
        [1, 3, 7].map((n) => [String(n), n === 1 ? "1 app" : `${n} apps`]),
      ],
    ],
    String(many),
    (v) => (many = Number(v)),
  );
  select(
    "Which sky",
    [
      [
        "The sky",
        [
          ["", "By the hour"],
          ["day", "Day"],
          ["dusk", "Dusk"],
          ["night", "Night"],
        ],
      ],
    ],
    sky,
    (v) => (sky = v),
  );
  document.body.append(bar);
  window.moments = {
    all: Object.values(MOMENTS).flatMap((g) => Object.keys(g)),
    plays: (id, n = 3, by = "night") => {
      which = id;
      many = n;
      sky = by;
      again();
    },
  };
}
