// The small railway on top of the page: the train has what can be taken, the phone has what is installed. All of it is
// one canvas. It is drawn only while something moves, and rests otherwise.

const TAU = Math.PI * 2;
export const cut = (v) => Math.min(1, Math.max(0, v));
export const part = (t, a, b) => cut((t - a) / (b - a));
export const mix = (a, b, p) => a + (b - a) * p;
export const ease = (p) => (p < 0.5 ? 4 * p ** 3 : 1 - (2 - 2 * p) ** 3 / 2);
export const slow = (p) => 1 - (1 - p) ** 3;
const spring = (p) =>
  p <= 0 ? 0 : p >= 1 ? 1 : 1 + 2.9 * (p - 1) ** 3 + 1.9 * (p - 1) ** 2;

const W = 393;
const H = 268;
const SKY = {
  day: {
    a: "#a9d5e0",
    b: "#e3f1e6",
    far: "#9cc9b4",
    near: "#6fa88f",
    rail: "#4d7f72",
    tie: "#7d9d92",
    star: 0,
    sun: 1,
  },
  dusk: {
    a: "#3f3a63",
    b: "#e59a6b",
    far: "#6b4a68",
    near: "#3c2f4a",
    rail: "#f0dccb",
    tie: "#8a6f78",
    star: 0.45,
    sun: 0,
  },
  night: {
    a: "#0d2a27",
    b: "#1a4a42",
    far: "#1f554b",
    near: "#0f2f2a",
    rail: "#c9dad2",
    tie: "#5f7f75",
    star: 1,
    sun: 0,
  },
};
export const skyAt = (hour) =>
  hour >= 8 && hour < 17
    ? "day"
    : (hour >= 17 && hour < 20) || (hour >= 6 && hour < 8)
      ? "dusk"
      : "night";
const FONT = "Overpass, system-ui, sans-serif";

const hill = (base, high) => {
  const p = new Path2D();
  p.moveTo(0, 230);
  for (let x = 0; x <= W * 2 + 9; x += 9)
    p.lineTo(
      x,
      base -
        high *
          (0.5 +
            0.5 * Math.sin((x / W) * TAU) +
            0.35 * Math.sin((x / W) * TAU * 3)),
    );
  p.lineTo(W * 2 + 9, 230);
  p.closePath();
  return p;
};
const FAR = hill(176, 34);
const NEAR = hill(206, 22);
const path = (d) => new Path2D(d);
const SHAPES = {
  foot: path("M-13 222-6 207H6L13 222ZM0 70 6 84H-6Z"),
  stripe: path("M58-10h10l-6 10 6 10H58l-6-10z"),
  loco: path("M82 208V167a7 7 0 0 1 7-7h34c18 0 31 20 31 40v8z"),
  window: path("M118 168h6c9 0 15 8 18 17h-24z"),
  band: path("M82 193h70l2 6H82z"),
  beam: path("M151 190 290 166V216L151 201Z"),
  tick: path("M62 147l9 9 17-19"),
  good: path("M-5 0-1.5 4 5-4"),
  star: path("M0-12 3-3 12 0 3 3 0 12-3 3-12 0-3-3Z"),
  desk: path("M-22 214h234l-8 8H-14z"),
};

// Where an app is: on the flat wagons, or in the phone.
export const wagons = (n) => (n <= 3 ? n : Math.ceil(n / 4));
const wide = (n) => (n <= 3 ? 42 : 58);
const car = (k, n) => 76 - wide(n) / 2 - (wide(n) + 6) * k;
export const seat = (k, n, tx) =>
  n <= 3
    ? [tx + car(k, n), 179, 0.86]
    : [tx + car(k >> 2, n) + (k & 1 ? -14 : 14), k & 2 ? 157 : 184, 0.58];
export const home = (k, n, px) =>
  n <= 4
    ? [px + 25 + (k & 1) * 36, 107 + (k >> 1) * 36, 26 / 44]
    : [px + 19 + (k % 3) * 24, 102 + ((k / 3) | 0) * 25, 19 / 44];

/** An app's icon as it is on an iPhone, drawn once. */
function rounded(image, name) {
  const c = document.createElement("canvas");
  c.width = c.height = 144;
  const g = c.getContext("2d");
  g.beginPath();
  g.roundRect(0, 0, 144, 144, 36);
  g.clip();
  if (image) g.drawImage(image, 0, 0, 144, 144);
  else {
    g.fillStyle = "#5f7f75";
    g.fillRect(0, 0, 144, 144);
    g.fillStyle = "#fff";
    g.font = `700 76px ${FONT}`;
    g.textAlign = "center";
    g.fillText((name[0] ?? "?").toUpperCase(), 72, 99);
  }
  return c;
}

export class Scene {
  sky = "night";
  sign = "";
  toots = -9;
  jumps = new Map();
  icons = [];

  constructor(canvas) {
    this.canvas = canvas;
    this.g = canvas.getContext("2d", { alpha: false });
    this.size();
  }

  /** As sharp as the screen, and no sharper than one sees. */
  size() {
    const wideNow = this.canvas.clientWidth || W;
    const fine = Math.min(2.5, window.devicePixelRatio || 1);
    const to = Math.round(wideNow * fine);
    if (this.canvas.width === to) return false;
    this.canvas.width = to;
    this.canvas.height = Math.round((to * H) / W);
    this.scale = to / W;
    this.back = undefined;
    return true;
  }

  /** `apps` are {id, name, icon}; those whose picture is not here yet have their first letter. */
  has(apps, changed) {
    this.icons = apps.map((a) => {
      const had = this.icons.find((x) => x.of === (a.icon || a.id));
      if (had) return had;
      const one = { of: a.icon || a.id, c: rounded(undefined, a.name) };
      if (a.icon) {
        const image = new Image();
        image.onload = () => {
          one.c = rounded(image, a.name);
          changed();
        };
        image.src = a.icon;
      }
      return one;
    });
  }

  /** The sky, its stars and its ground never change by themselves: they are one picture. */
  sees() {
    if (this.back && this.was === this.sky) return this.back;
    const p = SKY[this.sky];
    const c = document.createElement("canvas");
    c.width = this.canvas.width;
    c.height = this.canvas.height;
    const g = c.getContext("2d");
    g.scale(this.scale, this.scale);
    const sky = g.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, p.a);
    sky.addColorStop(1, p.b);
    g.fillStyle = sky;
    g.fillRect(0, 0, W, H);
    if (p.star)
      for (let i = 0; i < 34; i++) {
        g.globalAlpha = p.star * (0.35 + (i % 5) * 0.13);
        g.fillStyle = "#fff";
        g.beginPath();
        g.arc(
          (i * 83 + 17) % W,
          10 + ((i * 37) % 104),
          i % 5 ? 0.9 : 1.6,
          0,
          TAU,
        );
        g.fill();
      }
    this.was = this.sky;
    return (this.back = c);
  }

  // Small words for what is drawn all the time.
  box(x, y, w, h, r, fill, stroke, thick) {
    const { g } = this;
    g.beginPath();
    g.roundRect(x, y, w, h, r);
    if (fill) {
      g.fillStyle = fill;
      g.fill();
    }
    if (stroke) {
      g.strokeStyle = stroke;
      g.lineWidth = thick;
      g.stroke();
    }
  }
  disc(x, y, r, fill, o = 1) {
    const { g } = this;
    const had = g.globalAlpha;
    g.globalAlpha = had * o;
    g.fillStyle = fill;
    g.beginPath();
    g.arc(x, y, r, 0, TAU);
    g.fill();
    g.globalAlpha = had;
  }
  shape(p, fill) {
    this.g.fillStyle = fill;
    this.g.fill(p);
  }
  text(x, y, words, px, fill, bold = 700, align = "left") {
    const { g } = this;
    g.font = `${bold} ${px}px ${FONT}`;
    g.textAlign = align;
    g.fillStyle = fill;
    g.fillText(words, x, y);
  }
  at(x, y, draw, turn = 0, scale = 1, o = 1) {
    if (o <= 0) return;
    const { g } = this;
    g.save();
    g.globalAlpha *= o;
    g.translate(x, y);
    if (turn) g.rotate((turn * Math.PI) / 180);
    if (scale !== 1) g.scale(scale, scale);
    draw();
    g.restore();
  }

  /** One moment: what is where (`c`), `t` seconds after it began, at the time `clock`. */
  draw(c, t, clock) {
    const { g } = this;
    const p = SKY[this.sky];
    const n = Math.min(12, c.n);
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalAlpha = 1;
    g.drawImage(this.sees(), 0, 0);
    g.scale(this.scale, this.scale);

    this.disc(
      c.moon != null ? mix(30, 366, c.moon) : 322,
      c.moon != null ? 74 - 46 * Math.sin(c.moon * Math.PI) : 40,
      13,
      p.sun ? "#fff3c4" : "#f4efd8",
    );
    const way = c.way || 0;
    const wrap = (x, by) => -(((x % by) + by) % by);
    this.at(wrap(way * 0.12 + (c.drift || 0), W), 0, () =>
      this.shape(FAR, p.far),
    );
    this.at(wrap(way * 0.32, W), 0, () => this.shape(NEAR, p.near));
    const laid = c.laid ?? 1;
    this.at(
      wrap(way, 30),
      0,
      () => {
        for (let i = 0; i < 16; i++) this.box(i * 30, 233, 12, 14, 4, p.tie);
      },
      0,
      1,
      laid,
    );
    g.globalAlpha = 0.5;
    g.fillStyle = p.near;
    g.fillRect(0, 231, W, 37);
    g.globalAlpha = 1;
    g.fillStyle = p.rail;
    g.fillRect(0, 222, W * laid, 9);

    if (c.station != null) this.at(c.station, 0, () => this.station());
    if (c.signal != null)
      this.at(c.signal, 0, () => this.signal(c.arm || 0, t));
    if (c.buffer != null) this.at(c.buffer, 0, () => this.buffer(t));
    if (c.cell2 != null)
      this.at(c.cell2, 0, () => this.cell(n, "#8fb0a4", false));
    if (c.cell != null) this.at(c.cell, 0, () => this.cell(n, "#e4ebe8", true));
    if (c.big != null) this.at(c.big, 0, () => this.settings(t));
    if (c.desk != null) this.at(c.desk, 0, () => this.desk());

    const tx = c.train ?? -900;
    const cars = c.of || n;
    const m = c.cars ?? wagons(n);
    const bob = c.goes ? Math.sin(t * 21) * 0.7 : 0;
    const hop = Math.max(0, 1 - (clock - this.toots) / 0.45);
    const lift = bob - Math.sin(hop * Math.PI) * 5;
    if (tx > -700 && tx < 700) {
      const sm = clock - this.toots;
      for (let k = 0; k < 5; k++) {
        const a = part(sm, k * 0.07, k * 0.07 + 1.1);
        if (a > 0 && a < 1)
          this.disc(
            tx + 122 - a * 30 - k * 5,
            156 - a * 56 - k * 2,
            5 * (1 + a * 2.2),
            "#fff",
            0.5 * (1 - a),
          );
      }
      this.at(tx, lift, () => this.train(cars, m, tx + way, p, t));
    }
    // What is in the phone already, under what is coming in its place.
    for (const u of c.under || []) {
      if (u.at >= 12) continue;
      const [x, y, s] = home(u.at, n, c.cell);
      this.at(x, y, () => this.icon(u.k, u.gray ? 0.82 : 0), 0, s);
    }
    c.icons.forEach((i, k) => {
      if (!i || i.o === 0) return;
      const j = Math.max(0, 1 - (clock - (this.jumps.get(k) ?? -9)) / 0.5);
      this.at(
        i.x,
        i.y + (i.ride ? lift : 0) - Math.sin(j * Math.PI) * 16,
        () => this.rides(k, i, t),
        (i.r || 0) + j * 360,
        i.s * (i.k || 1),
        i.o ?? 1,
      );
    });
    if (c.snow)
      for (let k = 0; k < 26; k++)
        this.disc(
          (((k * 61 + Math.sin(t * 0.8 + k) * 14 + t * 6) % 400) + 400) % 400,
          (k * 47 + t * (16 + (k % 4) * 7)) % 230,
          1 + (k % 3) * 0.7,
          "#fff",
          0.7,
        );
    const sm = clock - this.toots;
    if (sm >= 0 && sm < 1.1) {
      g.globalAlpha = 1 - part(sm, 0.6, 1.1);
      this.text(
        Math.min(330, Math.max(10, tx + 98)),
        72 - 18 * slow(part(sm, 0, 0.8)),
        "Toot!",
        17,
        "#fff",
      );
      g.globalAlpha = 1;
    }
  }

  icon(k, gray) {
    const one = this.icons[k];
    if (!one) return;
    this.g.drawImage(one.c, -22, -22, 44, 44);
    if (gray) {
      this.g.globalAlpha *= gray;
      this.box(-22, -22, 44, 44, 11, "#5b6664");
    }
  }
  rides(k, i, t) {
    const { g } = this;
    g.save();
    this.icon(k, i.gray || 0);
    g.restore();
    if (i.ring != null) {
      g.strokeStyle = "#ffd96a";
      g.lineWidth = 4;
      g.lineCap = "round";
      g.beginPath();
      g.arc(
        0,
        0,
        27,
        -Math.PI / 2,
        -Math.PI / 2 + TAU * Math.max(0.001, i.ring),
      );
      g.stroke();
    }
    if (i.stamp)
      this.at(
        19,
        -19,
        () => {
          this.disc(0, 0, 11, "#3fbf7f");
          g.strokeStyle = "#143a34";
          g.lineWidth = 3;
          g.lineCap = g.lineJoin = "round";
          g.stroke(SHAPES.good);
        },
        0,
        mix(2.4, 1, spring(i.stamp)),
        cut(i.stamp * 3),
      );
    if (i.fresh)
      this.at(
        -19,
        -19,
        () => this.shape(SHAPES.star, "#ffd96a"),
        (t * 40) % 360,
        1,
        i.fresh,
      );
    if (i.land > 0 && i.land < 1) {
      g.globalAlpha *= 1 - i.land;
      g.strokeStyle = "#ffd96a";
      g.lineWidth = 4;
      g.beginPath();
      g.arc(0, 0, mix(22, 58, slow(i.land)), 0, TAU);
      g.stroke();
    }
  }

  train(n, m, moved, p, t) {
    const { g } = this;
    const band = "#3fbf7f";
    if (!p.sun) {
      this.lit ??= (() => {
        const l = g.createLinearGradient(151, 0, 290, 0);
        l.addColorStop(0, "rgba(255,246,207,.34)");
        l.addColorStop(1, "rgba(255,246,207,0)");
        return l;
      })();
      this.shape(SHAPES.beam, this.lit);
    }
    const w = wide(n);
    for (let k = 0; k < m; k++) {
      const x = car(k, n);
      this.box(x - w / 2, 198, w, 10, 3, "#8fb0a4");
      this.box(x + w / 2 - 1, 201, 9, 4, 0, "#8fb0a4");
    }
    const cx = (m ? car(m - 1, n) - w / 2 - 6 : 76) - 142;
    this.box(cx, 160, 142, 48, 7, "#e9f0ec");
    for (let k = 0; k < 4; k++)
      this.box(cx + 12 + k * 30, 170, 22, 16, 3, p.sun ? "#a9d5e0" : "#ffe9a8");
    this.box(cx, 193, 142, 6, 0, band);
    this.shape(SHAPES.loco, "#e9f0ec");
    this.shape(SHAPES.window, "#143a34");
    this.box(90, 170, 20, 15, 3, "#ffe9a8");
    this.shape(SHAPES.band, band);
    this.disc(149, 196, 4, "#fff6cf");
    const at = [98, 136];
    for (let k = 0; k < m; k++)
      at.push(car(k, n) - w * 0.28, car(k, n) + w * 0.28);
    at.push(cx + 22, cx + 46, cx + 98, cx + 122);
    const turn = moved / 9;
    g.strokeStyle = "#c9dad2";
    for (const x of at) {
      this.disc(x, 213, 9, "#0a1615");
      g.lineWidth = 3;
      g.beginPath();
      g.arc(x, 213, 9, 0, TAU);
      g.stroke();
      g.lineWidth = 2;
      g.beginPath();
      g.moveTo(x - 5 * Math.cos(turn), 213 - 5 * Math.sin(turn));
      g.lineTo(x + 5 * Math.cos(turn), 213 + 5 * Math.sin(turn));
      g.stroke();
    }
  }
  station() {
    this.box(-300, 207, 420, 16, 3, "#8fb0a4");
    this.box(-300, 207, 420, 4, 3, "#dfe9e4");
    this.box(-8, 140, 6, 68, 0, "#5f7f75");
    this.box(76, 140, 6, 68, 0, "#5f7f75");
    this.box(-20, 108, 114, 36, 6, "#143a34", "#f3f8f5", 3);
    let px = 20;
    this.g.font = `700 ${px}px ${FONT}`;
    const long = this.g.measureText(this.sign).width;
    if (long > 100) px = Math.max(10, (px * 100) / long);
    this.text(37, 126 + px * 0.35, this.sign, px, "#f3f8f5", 700, "center");
    this.box(-122, 118, 4, 90, 0, "#5f7f75");
    this.disc(-120, 114, 20, "#ffd96a", 0.16);
    this.disc(-120, 114, 7, "#fff1b8");
  }
  signal(a, t) {
    const free = a > 0.4;
    this.disc(
      0,
      98,
      33 + 4 * Math.sin(t * 2.2),
      free ? "#3fbf7f" : "#ffd96a",
      0.14 + 0.09 * Math.sin(t * 2.2),
    );
    this.box(-6, 92, 12, 130, 0, "#c9dad2");
    this.box(1, 92, 5, 130, 0, "#8fb0a4");
    this.shape(SHAPES.foot, "#8fb0a4");
    this.at(
      0,
      98,
      () => {
        this.box(-6, -10, 84, 20, 4, free ? "#3fbf7f" : "#e0574b");
        this.shape(SHAPES.stripe, free ? "#d5f3e2" : "#f7d9d4");
      },
      mix(12, -24, spring(a)),
    );
    this.disc(0, 98, 14, "#8fb0a4");
    this.disc(0, 98, 9, "#fff1b8");
    this.disc(0, 98, 6, free ? "#3fbf7f" : "#ffd96a");
  }
  buffer(t) {
    this.box(-4, 176, 10, 46, 2, "#8fb0a4");
    this.box(-10, 182, 8, 30, 3, "#e0574b");
    this.disc(1, 168, 18, "#e0574b", 0.16 + 0.12 * Math.sin(t * 2));
    this.disc(1, 168, 7, "#e0574b");
  }
  cell(n, frame, slots) {
    this.box(0, 66, 86, 156, 15, "#0a1615", frame, 4);
    this.box(31, 74, 24, 7, 3.5, frame);
    if (!slots) return;
    for (let k = 0; k < (n <= 4 ? 6 : 12); k++) {
      const [x, y, z] = home(k, n, 0);
      const w = 44 * z;
      this.box(x - w / 2, y - w / 2, w, w, w / 4, "#24423c");
    }
  }
  /** What to do in Settings, shown by a finger, every seven seconds anew. */
  settings(t) {
    const { g } = this;
    const u = t % 7;
    const press = (a) =>
      part(u, a, a + 0.18) * (1 - part(u, a + 0.18, a + 0.42));
    this.box(0, 22, 150, 260, 22, "#0a1615", "#e4ebe8", 5);
    this.box(54, 31, 42, 10, 5, "#e4ebe8");
    this.text(16, 64, "Settings", 15, "#fff");
    this.box(12, 74, 126, 30, 8, "#24302f");
    this.box(12, 148, 126, 70, 8, "#24302f");
    for (const [x, y, w, h] of [
      [50, 83, 58, 5],
      [50, 92, 38, 4],
      [24, 160, 70, 5],
      [24, 181, 52, 5],
      [24, 202, 62, 5],
    ])
      this.box(x, y, w, h, 2, "#52625f");
    this.disc(30, 89, 9, "#52625f");
    this.box(12, 110, 126, 32, 8, press(1.5) > 0.1 ? "#3d6b9c" : "#2b4a45");
    this.text(22, 130, "Profile Downloaded", 11, "#fff", 600);
    const o = part(u, 2, 2.35) * (1 - part(u, 4.4, 4.75));
    if (o > 0) {
      g.save();
      g.beginPath();
      g.roundRect(3, 24, 144, 256, 20);
      g.clip();
      this.at(
        0,
        (1 - slow(part(u, 2, 2.4))) * 150 + slow(part(u, 4.4, 4.8)) * 160,
        () => {
          this.box(5, 78, 140, 210, 12, "#1c2827");
          this.text(18, 102, "Cancel", 11, "#8bbcf0", 400);
          this.box(
            90,
            87,
            46,
            22,
            11,
            press(3.6) > 0.1 ? "#1c7d4d" : "#2f6fb0",
          );
          this.text(113, 102, "Install", 11, "#fff", 700, "center");
          this.box(58, 124, 34, 34, 8, "#52625f");
          this.text(75, 177, "Add this iPhone", 11, "#fff", 400, "center");
        },
        0,
        1,
        o,
      );
      g.restore();
    }
    const k = spring(part(u, 4.7, 5.1));
    if (k > 0)
      this.at(
        75 * (1 - k),
        146 * (1 - k),
        () => {
          this.disc(75, 146, 28, "#3fbf7f");
          g.strokeStyle = "#fff";
          g.lineWidth = 6;
          g.lineCap = g.lineJoin = "round";
          g.stroke(SHAPES.tick);
        },
        0,
        Math.max(0.01, k),
        1 - part(u, 6.4, 6.8),
      );
    const a = ease(part(u, 0.4, 1.4));
    const b = ease(part(u, 2.5, 3.5));
    this.disc(
      mix(mix(128, 96, a), 113, b),
      mix(mix(230, 126, a), 98, b),
      11 * (1 - 0.28 * (press(1.5) + press(3.6))),
      "#fff",
      0.55 * part(u, 0.2, 0.5) * (1 - part(u, 4, 4.3)),
    );
  }
  desk() {
    this.box(0, 86, 190, 122, 9, "#0a1615", "#e4ebe8", 5);
    this.shape(SHAPES.desk, "#e4ebe8");
    this.box(16, 102, 70, 8, 4, "#e4ebe8");
    this.box(16, 118, 100, 5, 2.5, "#52625f");
    this.box(16, 129, 84, 5, 2.5, "#52625f");
    this.box(126, 102, 48, 48, 5, "#fff");
    for (const [x, y, w] of [
      [131, 107, 12],
      [157, 107, 12],
      [131, 133, 12],
      [148, 110, 5],
      [148, 122, 9],
      [160, 128, 8],
      [150, 138, 7],
    ])
      this.box(x, y, w, w, 0, "#0a1615");
  }
}
