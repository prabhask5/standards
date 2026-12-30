// A chart's many small marks coming on: hundreds of lamps light, runs fall, hours show. As parts of the
// drawing each would be a thing of its own to style and paint again for every frame; on one canvas over
// the drawing they are a moment's work, however many there are. The drawing holds the marks all along
// (its places, colours and turns are read from it here), and takes over once they have arrived.

const FALL = 40;
const EDGE = 12;

/** CSS's cubic-bezier(). */
function bezier(x1: number, y1: number, x2: number, y2: number) {
  const at = (a: number, b: number, t: number) => ((1 - 3 * b + 3 * a) * t + (3 * b - 6 * a)) * t * t + 3 * a * t;
  return (x: number) => {
    let low = 0;
    let high = 1;
    for (let i = 0; i < 14; i++) {
      const t = (low + high) / 2;
      if (at(x1, x2, t) < x) low = t;
      else high = t;
    }
    return at(y1, y2, (low + high) / 2);
  };
}
/** A curve, worked out once: a frame only looks it up. */
function curve(...points: [number, number, number, number]) {
  const f = bezier(...points);
  const all = Float32Array.from({ length: 129 }, (_, i) => f(i / 128));
  return (t: number) => all[Math.round(Math.min(1, Math.max(0, t)) * 128)]!;
}
const pops = curve(0.3, 2, 0.5, 1);
const lands = curve(0.3, 1.4, 0.5, 1);

const LONG = { lamp: 450, drop: 600, cell: 400 };
interface Mark {
  kind: keyof typeof LONG;
  /** When it is its turn, in ms. */
  turn: number;
  x: number;
  y: number;
  r: number;
  w: number;
  h: number;
  fill: string;
  stroke: string;
  inside: number;
  line: number;
  whole: number;
}

function marksOf(svg: SVGSVGElement): Mark[] {
  // What marks of one kind and state look like is asked once.
  const looks = new Map<string, Pick<Mark, "fill" | "stroke" | "inside" | "line">>();
  return [...svg.querySelectorAll<SVGElement>(".lit circle, .drop, .cell")].map((el) => {
    const n = (name: string) => Number(el.getAttribute(name) ?? 0);
    const lamp = el.parentElement!.classList.contains("lit");
    const kind = lamp ? "lamp" : el.classList.contains("drop") ? "drop" : "cell";
    const own = lamp ? (el.parentElement as unknown as SVGElement) : el;
    const key = own.getAttribute("class")!;
    let like = looks.get(key);
    if (!like) {
      const look = getComputedStyle(el);
      like = {
        fill: look.fill,
        stroke: look.stroke,
        inside: Number(look.fillOpacity),
        line: look.stroke === "none" ? 0 : parseFloat(look.strokeWidth),
      };
      looks.set(key, like);
    }
    return {
      kind,
      turn: parseFloat(own.style.getPropertyValue("--d")) || 0,
      x: kind === "cell" ? n("x") : n("cx"),
      y: kind === "cell" ? n("y") : n("cy"),
      r: n("r"),
      w: n("width"),
      h: n("height"),
      whole: Number(own.style.getPropertyValue("--o") || 1),
      ...like,
    };
  });
}

/** Plays the marks of a drawing once; `done` when they stand where the drawing has them. Returns how to stop. */
export function play(svg: SVGSVGElement, done: () => void): () => void {
  const marks = marksOf(svg);
  const pen = marks.length ? document.createElement("canvas") : undefined;
  const g = pen?.getContext("2d");
  if (!pen || !g) {
    done();
    return () => {};
  }
  const width = svg.clientWidth + 2 * EDGE;
  const height = svg.clientHeight + FALL + EDGE;
  const fine = Math.min(2, devicePixelRatio);
  pen.width = Math.ceil(width * fine);
  pen.height = Math.ceil(height * fine);
  pen.className = "cast";
  pen.ariaHidden = "true";
  pen.style.cssText = `left:${-EDGE}px;top:${-FALL}px;width:${width}px;height:${height}px`;
  svg.after(pen);
  g.scale(fine, fine);
  g.translate(EDGE, FALL);

  const end = Math.max(...marks.map((m) => m.turn + LONG[m.kind]));
  let began = 0;
  let before = 0;
  let frame = 0;
  const step = (now: number) => {
    began ||= now;
    const t = now - began;
    // Only the stretch where something still moves is wiped and drawn again: what has landed stays.
    let from = Infinity;
    let to = -Infinity;
    for (const m of marks) {
      if (t <= m.turn || before >= m.turn + LONG[m.kind]) continue;
      from = Math.min(from, m.x - m.r * 2 - 2);
      to = Math.max(to, m.x + m.r * 2 + m.w + 2);
    }
    before = t;
    g.save();
    g.beginPath();
    g.rect(from, -FALL, Math.max(0, to - from), height);
    g.clip();
    g.clearRect(from, -FALL, Math.max(0, to - from), height);
    for (const m of marks) {
      const on = Math.min(1, (t - m.turn) / LONG[m.kind]);
      if (on <= 0 || m.x + m.r * 2 + m.w + 2 < from || m.x - m.r * 2 - 2 > to) continue;
      const seen = m.kind === "lamp" ? 1 : Math.min(1, m.kind === "drop" ? on / 0.45 : on) * m.whole;
      g.beginPath();
      if (m.kind === "cell") g.roundRect(m.x, m.y, m.w, m.h, 2);
      else g.arc(m.x, m.kind === "drop" ? m.y - FALL * (1 - lands(on)) : m.y, m.kind === "lamp" ? m.r * pops(on) : m.r, 0, 7);
      g.globalAlpha = seen * m.inside;
      g.fillStyle = m.fill;
      g.fill();
      if (m.line) {
        g.globalAlpha = seen;
        g.strokeStyle = m.stroke;
        g.lineWidth = m.line;
        g.stroke();
      }
    }
    g.restore();
    if (t < end) frame = requestAnimationFrame(step);
    else {
      done();
      // The drawing is there with the next frame, and only then does its stand-in go.
      frame = requestAnimationFrame(() => pen.remove());
    }
  };
  frame = requestAnimationFrame(step);
  return () => {
    cancelAnimationFrame(frame);
    if (!pen.isConnected) return;
    pen.animate({ opacity: [1, 0] }, { duration: 180, easing: "ease-out", fill: "forwards" }).onfinish = () => pen.remove();
  };
}
