// How the app opens: the line of its icon is laid, the signal goes up, and the train takes one in. Every moment is
// drawn from the time alone. The page behind it is made meanwhile and waits for nothing.
import { BASE } from "./mode";
import { still } from "./motion";

const END = 2700;
const HOUSE = "#143a34";
const SIGNAL = "#dfe8e4";
const GREEN = "#3fbf7f";
const COACH = "#e9f0ec";
const LIGHT = "#fff6cf";

const cut = (x: number) => Math.min(1, Math.max(0, x));
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
/** How far a time is from one moment to another. */
const from = (t: number, a: number, b: number) => cut((t - a) / (b - a));
const eases = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2);
const slows = (t: number) => 1 - (1 - t) ** 3;
/** A little too far, and back. */
const springs = (t: number) => 1 + 2.9 * (t - 1) ** 3 + 1.9 * (t - 1) ** 2;
/** The same for the same numbers, and otherwise anything. */
const any = (a: number, b: number) => {
  const v = Math.sin(a * 127.1 + b * 311.7) * 43758.5453;
  return v - Math.floor(v);
};

export function moment(x: CanvasRenderingContext2D, ms: number, W: number, H: number): void {
  const u = Math.min(330, W * 0.85) / 52; // the icon is 64 wide, and its middle is the page's
  const X = (a: number) => W / 2 + (a - 32) * u;
  const Y = (b: number) => H / 2 + (b - 30) * u;
  const circle = (a: number, b: number, r: number) => {
    x.beginPath();
    x.arc(a, b, Math.max(0, r), 0, Math.PI * 2);
  };
  const line = (...at: number[]) => {
    x.beginPath();
    x.moveTo(at[0]!, at[1]!);
    for (let i = 2; i < at.length; i += 2) x.lineTo(at[i]!, at[i + 1]!);
  };
  const box = (of: string, a: number, b: number, w: number, h: number) => {
    x.fillStyle = of;
    x.fillRect(a, b, w, h);
  };
  const coach = Math.max(W * 1.05, 620);
  const long = coach * 2 + 260;
  const goes = from(ms, 1280, 2680);
  const front = mix(-60, W + long + 140, goes ** 1.15);
  const tail = front - long;
  const shakes = Math.sin(ms * 0.7) * 2.6 * from(ms, 1040, 1300) * (1 - from(ms, 2300, 2600));

  box(HOUSE, 0, 0, W, H);
  x.save();
  x.translate(0, shakes);
  x.lineCap = "round";
  x.strokeStyle = SIGNAL;
  // the line, and its sleepers from the middle outwards
  const laid = eases(from(ms, 60, 620));
  if (laid > 0) {
    x.lineWidth = 5 * u;
    line(X(32) - laid * W * 0.75, Y(44), X(32) + laid * W * 0.75, Y(44));
    x.stroke();
    x.lineWidth = 3.4 * u;
    x.globalAlpha = 0.45;
    const n = Math.ceil(W / u / 16) + 1;
    for (let i = -n; i <= n; i++) {
      const late = Math.abs(i) * 38;
      const down = springs(from(ms, 180 + late, 360 + late));
      if (down <= 0.02) continue;
      line(X(32 + i * 8), Y(51), X(32 + i * 8), Y(51 + 3 * down));
      x.stroke();
    }
    x.globalAlpha = 1;
  }
  // the signal
  const up = springs(from(ms, 360, 680));
  const arm = springs(from(ms, 600, 800));
  const top = 44 - 24 * up;
  if (up > 0.02) {
    x.lineWidth = 5 * u;
    line(X(22), Y(44), X(22), Y(top));
    x.stroke();
    if (arm > 0.02) {
      x.save();
      x.translate(X(22), Y(top));
      x.rotate((mix(14, -16.3, springs(from(ms, 880, 1140))) * Math.PI) / 180);
      x.strokeStyle = ms > 960 ? GREEN : "#e0574b";
      x.lineWidth = 8 * u;
      line(0, 0, 25 * u * arm, 0);
      x.stroke();
      x.restore();
    }
    x.fillStyle = SIGNAL;
    circle(X(22), Y(top), 5 * u);
    x.fill();
    const lamp = from(ms, 960, 1400);
    if (lamp > 0 && lamp < 1) {
      x.globalAlpha = 1 - lamp;
      x.strokeStyle = GREEN;
      x.lineWidth = 3 * u * (1 - lamp);
      circle(X(22), Y(top), (6 + 26 * slows(lamp)) * u);
      x.stroke();
      x.globalAlpha = 1;
    }
  }
  x.restore();
  // the train's light comes first
  const light = from(ms, 980, 1330) * (1 - from(front, W * 0.8, W * 1.2));
  if (light > 0) {
    const f = Math.max(front, -10);
    const g = x.createLinearGradient(f, 0, f + W * 1.05, 0);
    g.addColorStop(0, LIGHT);
    g.addColorStop(1, `${LIGHT}00`);
    x.globalAlpha = light * 0.8;
    x.fillStyle = g;
    line(f, H * 0.74, f + W * 1.05, H * 0.2, f + W * 1.05, H * 1.05, f, H * 0.86);
    x.fill();
    x.globalAlpha = 1;
  }
  if (goes <= 0) return;
  // behind it is the page
  if (tail > -1) x.clearRect(-2, -2, tail + 3, H + 4);
  // the train is far too big for the page: what goes by is windows and a green line
  x.save();
  x.translate(0, shakes * 0.6);
  x.beginPath();
  x.moveTo(tail, -20);
  x.lineTo(front - 300, -20);
  x.bezierCurveTo(front - 110, -20, front - 20, H * 0.46, front, H * 0.84);
  x.lineTo(front, H + 20);
  x.lineTo(tail, H + 20);
  x.closePath();
  x.fillStyle = COACH;
  x.fill();
  x.clip();
  box(GREEN, tail, H * 0.62, long, H * 0.045);
  box(HOUSE, tail, H * 0.69, long, H * 0.4);
  box("#0c2723", tail, H * 0.92, long, H * 0.2);
  for (let i = 0; i < 6; i++) {
    const w = (coach / 3) * 0.72;
    const a = tail + (i * coach) / 3 + (coach / 3) * 0.14;
    x.fillStyle = "#1f5148";
    x.beginPath();
    x.roundRect(a, H * 0.17, w, H * 0.33, 20);
    x.fill();
    x.fillStyle = "#bfe5d3";
    x.globalAlpha = 0.5;
    line(a + w * 0.3, H * 0.17, a + w * 0.62, H * 0.17, a + w * 0.36, H * 0.5, a + w * 0.04, H * 0.5);
    x.fill();
    x.globalAlpha = 1;
  }
  box("#14211f", tail + coach - 9, -20, 18, H + 40);
  x.fillStyle = "#1f5148";
  x.beginPath();
  x.moveTo(front - 236, H * 0.17);
  x.bezierCurveTo(front - 140, H * 0.17, front - 84, H * 0.38, front - 72, H * 0.5);
  x.lineTo(front - 236, H * 0.5);
  x.fill();
  x.fillStyle = LIGHT;
  circle(front - 48, H * 0.78, 16);
  x.fill();
  x.restore();
  // and the wind behind it
  if (tail > -W * 0.2 && tail < W * 1.4) {
    x.strokeStyle = COACH;
    x.lineCap = "round";
    x.globalAlpha = 0.8;
    for (let i = 0; i < 18; i++) {
      const y = H * (0.04 + 0.92 * any(i, 8));
      const a = tail - 10 - 70 * any(i, 11);
      x.lineWidth = 1 + 4 * any(i, 10);
      line(a, y, a - 40 - W * 0.4 * any(i, 9), y);
      x.stroke();
    }
    x.globalAlpha = 1;
  }
}

/** Plays it over the page. A tap or a key ends it, and presses nothing of what is behind. */
export function plays(): Promise<void> {
  if (still()) return Promise.resolve();
  return new Promise((done) => {
    const at = document.createElement("canvas");
    at.className = "opening";
    at.setAttribute("aria-hidden", "true");
    const x = at.getContext("2d");
    if (!x) return done();
    let W = 0;
    let H = 0;
    let now = 0;
    const draws = () => {
      x.clearRect(0, 0, W, H);
      moment(x, now, W, H);
    };
    const fits = () => {
      W = innerWidth;
      H = innerHeight;
      const fine = Math.min(2, devicePixelRatio || 1);
      at.width = Math.round(W * fine);
      at.height = Math.round(H * fine);
      x.scale(fine, fine);
      draws();
    };
    fits();
    document.body.append(at);
    let began = 0;
    const ends = (e?: Event) => {
      if (e?.type === "keydown" && ["Tab", "Escape", "Enter", " "].includes((e as KeyboardEvent).key)) e.preventDefault();
      began = -Infinity;
      window.removeEventListener("keydown", ends, true);
      window.removeEventListener("resize", fits);
      at.remove();
      done();
    };
    at.addEventListener("pointerdown", (e) => e.preventDefault());
    at.addEventListener("click", ends);
    window.addEventListener("keydown", ends, true);
    window.addEventListener("resize", fits); // (an app on an iPhone gets its height a moment after it began)
    const next = (time: number) => {
      began ||= time;
      now = time - began;
      if (now >= END) return ends();
      if (!at.isConnected) return;
      draws();
      requestAnimationFrame(next);
    };
    requestAnimationFrame(next);
  });
}

/** Only when the app is started: from the Home Screen, or at its first page in a new tab. Not when a tab is loaded again,
 *  and not for whoever follows a link to one of its pages. */
export function opens(): void {
  const SEEN = "standards-opened";
  try {
    if (sessionStorage.getItem(SEEN)) return;
    sessionStorage.setItem(SEEN, "1");
  } catch {
    return;
  }
  const app = matchMedia("(display-mode: standalone)").matches || (navigator as { standalone?: boolean }).standalone === true;
  if (still() || document.hidden || (!app && (location.pathname !== (BASE || "/") || document.referrer))) return;
  void plays();
}
